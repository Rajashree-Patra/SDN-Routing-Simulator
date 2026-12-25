from flask import Flask, jsonify
from flask_cors import CORS
from flask_socketio import SocketIO

from backend.controllers.topology_controller import topology_api
from backend.controllers.routing_controller import routing_api
from backend.controllers.simulation_controller import simulation_api
from backend.controllers.live_controller import live_api

app = Flask(__name__)
CORS(app)

socketio = SocketIO(app, cors_allowed_origins="*")

app.register_blueprint(topology_api)
app.register_blueprint(routing_api)
app.register_blueprint(simulation_api)
app.register_blueprint(live_api)


@app.route("/")
def home():
    return jsonify({
        "message": "SDN Routing Simulator Backend is Running!",
        "status": "success"
    })


if __name__ == "__main__":
    socketio.run(app, host="127.0.0.1", port=5000, debug=False)