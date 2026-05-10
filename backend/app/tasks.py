import asyncio
import uuid
from app.services.transcription import transcribe_segments
from app.services.intelligence import run_intelligence
from app.services.rag import chunk_transcript, build_or_load_index
from app.services.redis_state import append_event, set_state
from app.db import SessionLocal
from app.models import Call, Transcript, Insight

def process_call_task(call_id: str, audio_path: str):
    """Background task for processing a call"""
    
    try:
        # Update status
        set_state(call_id, {"status": "processing", "progress": 5})
        append_event(call_id, {"type": "status", "status": "processing", "progress": 5})
        
        # Step 1: Transcribe
        append_event(call_id, {"type": "status", "status": "transcribing", "progress": 10})
        segments, language = transcribe_segments(audio_path)
        
        # Step 2: Save transcripts to DB
        db = SessionLocal()
        try:
            call = db.query(Call).filter(Call.id == uuid.UUID(call_id)).first()
            if call:
                call.language = language or "auto"
                if segments:
                    call.duration = float(segments[-1]["end_time"])
                db.commit()
            
            for seg in segments:
                db.add(Transcript(
                    call_id=uuid.UUID(call_id),
                    speaker=seg["speaker"],
                    text=seg["text"],
                    start_time=seg["start_time"],
                    end_time=seg["end_time"],
                ))
            db.commit()
        finally:
            db.close()
        
        # Step 3: Generate insights
        append_event(call_id, {"type": "status", "status": "analyzing", "progress": 50})
        insights = run_intelligence(segments)
        
        # Step 4: Build RAG index
        append_event(call_id, {"type": "status", "status": "indexing", "progress": 80})
        chunks = chunk_transcript(segments)
        build_or_load_index(call_id, chunks)
        
        # Step 5: Save insights to DB
        db = SessionLocal()
        try:
            insight = db.query(Insight).filter(Insight.call_id == uuid.UUID(call_id)).first()
            if not insight:
                insight = Insight(
                    call_id=uuid.UUID(call_id),
                    objections=insights.get("objections", []),
                    action_items=insights.get("action_items", []),
                    sentiment_timeline=insights.get("sentiment_timeline", []),
                    call_score=insights.get("call_score", {}),
                )
                db.add(insight)
            else:
                insight.objections = insights.get("objections", [])
                insight.action_items = insights.get("action_items", [])
                insight.sentiment_timeline = insights.get("sentiment_timeline", [])
                insight.call_score = insights.get("call_score", {})
            db.commit()
        finally:
            db.close()
        
        # Step 6: Mark complete
        append_event(call_id, {"type": "completed", "progress": 100})
        set_state(call_id, {"status": "completed", "progress": 100})
        
        return {"call_id": call_id, "status": "completed", "segments": len(segments)}
        
    except Exception as e:
        append_event(call_id, {"type": "error", "message": str(e)})
        set_state(call_id, {"status": "failed", "error": str(e)})
        raise e