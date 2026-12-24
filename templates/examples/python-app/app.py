import os
import socket
from flask import Flask, jsonify

app = Flask(__name__)


@app.route("/")
def index():
    return jsonify(
        app="python-demo",
        status="ok",
        env=os.getenv("APP_ENV", "local"),
        pod=socket.gethostname(),
        db_configured=bool(os.getenv("DATABASE_URL")),
    )


@app.route("/health")
def health():
    return jsonify(status="healthy"), 200


if __name__ == "__main__":
    port = int(os.getenv("PORT", "8080"))
    app.run(host="0.0.0.0", port=port)
