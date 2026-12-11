import os
from flask import Flask
from flask_cors import CORS
from dotenv import load_dotenv


def create_app() -> Flask:
    load_dotenv()

    app = Flask(__name__)
    CORS(app)

    from app.routes import api_bp
    app.register_blueprint(api_bp)

    return app
