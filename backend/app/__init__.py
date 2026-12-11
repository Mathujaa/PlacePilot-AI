import os
from flask import Flask, jsonify
from flask_cors import CORS
from dotenv import load_dotenv
from werkzeug.exceptions import HTTPException
from app.db import create_db_engine, create_session_factory, init_db


def create_app(database_url: str | None = None) -> Flask:
    load_dotenv()

    app = Flask(__name__)

    raw_origins = os.getenv(
        "CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
    )
    allowed_origins = [o.strip() for o in raw_origins.split(",") if o.strip()]
    CORS(app, resources={r"/api/*": {"origins": allowed_origins}})

    engine = create_db_engine(database_url)
    init_db(engine)
    session_factory = create_session_factory(engine)

    app.extensions["db_engine"] = engine
    app.extensions["session_factory"] = session_factory

    from app.routes import api_bp
    app.register_blueprint(api_bp)

    @app.errorhandler(HTTPException)
    def handle_http_exception(exc: HTTPException):
        return jsonify({"error": exc.name, "message": exc.description}), exc.code

    @app.errorhandler(Exception)
    def handle_unexpected_exception(_exc: Exception):
        return jsonify({
            "error": "Internal Server Error",
            "message": "An unexpected error occurred.",
        }), 500

    return app
