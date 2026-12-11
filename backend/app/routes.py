from flask import Blueprint, jsonify

api_bp = Blueprint("api", __name__)


@api_bp.get("/api/health")
def health_check():
    return jsonify({
        "status": "ok",
        "service": "PlacePilot AI Backend",
        "phase": 1,
    }), 200
