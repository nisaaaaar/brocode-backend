import os
import random
from flask import Flask, request, jsonify
from flask_cors import CORS
from flask_socketio import SocketIO, join_room, leave_room, emit
from dotenv import load_dotenv

load_dotenv()

app = Flask(__name__)
CORS(app, resources={r"/*": {"origins": "*"}})
app.config['SECRET_KEY'] = os.getenv("SECRET_KEY", "devsecret")

# Use eventlet for WebSockets
socketio = SocketIO(app, cors_allowed_origins="*", async_mode='eventlet')

# In-memory room state (swap with Redis/Postgres later)
rooms = {}  
# rooms[room_id] = {
#   "code": "text",
#   "language": "javascript",
#   "users": { sid: {"username": "...", "color": "#aabbcc"} }
# }

def random_color():
    return "#{:06x}".format(random.randint(0, 0xFFFFFF))

@app.get("/health")
def health():
    return jsonify({"status": "ok"})

@app.get("/room/<room_id>")
def room_state(room_id):
    """Fetch current state so late joiners get the latest code & language."""
    room = rooms.get(room_id)
    return jsonify({
        "code": room["code"] if room else "",
        "language": room["language"] if room else "javascript"
    })

@socketio.on("connect")
def on_connect():
    emit("connected", {"sid": request.sid})

@socketio.on("join")
def on_join(data):
    # data = {roomId, username}
    room_id = (data.get("roomId") or "").strip()
    username = (data.get("username") or "").strip() or "Guest"
    if not room_id:
        emit("error", {"message": "roomId required"})
        return

    if room_id not in rooms:
        rooms[room_id] = {"code": "", "language": "javascript", "users": {}}

    # assign user
    color = random_color()
    rooms[room_id]["users"][request.sid] = {"username": username, "color": color}
    join_room(room_id)

    # Acknowledge join + send current room state
    emit("joined", {
        "roomId": room_id,
        "sid": request.sid,
        "username": username,
        "color": color,
        "code": rooms[room_id]["code"],
        "language": rooms[room_id]["language"],
        "members": [
            {"sid": sid, **u} for sid, u in rooms[room_id]["users"].items()
        ],
    })

    # Notify others
    emit("member_joined", {
        "sid": request.sid,
        "username": username,
        "color": color,
    }, to=room_id, include_self=False)

@socketio.on("code_change")
def on_code_change(data):
    # data = {roomId, code, originSid}
    room_id = data.get("roomId")
    code = data.get("code", "")
    origin_sid = data.get("originSid")

    if room_id not in rooms:
        return
    rooms[room_id]["code"] = code

    # Broadcast to others in the room
    emit("code_update", {
        "code": code,
        "originSid": origin_sid
    }, to=room_id, include_self=False)

@socketio.on("language_change")
def on_language_change(data):
    # data = {roomId, language}
    room_id = data.get("roomId")
    language = data.get("language", "javascript")

    if room_id not in rooms:
        return
    rooms[room_id]["language"] = language

    emit("language_update", {"language": language}, to=room_id, include_self=False)

@socketio.on("cursor_move")
def on_cursor_move(data):
    # data = {roomId, position: {lineNumber, column}, selection?: {start,end}}
    room_id = data.get("roomId")
    position = data.get("position")
    selection = data.get("selection")

    if room_id not in rooms or request.sid not in rooms[room_id]["users"]:
        return

    user = rooms[room_id]["users"][request.sid]
    emit("cursor_update", {
        "sid": request.sid,
        "username": user["username"],
        "color": user["color"],
        "position": position,
        "selection": selection
    }, to=room_id, include_self=False)

@socketio.on("leave")
def on_leave(data):
    room_id = data.get("roomId")
    if room_id in rooms and request.sid in rooms[room_id]["users"]:
        user = rooms[room_id]["users"].pop(request.sid)
        leave_room(room_id)
        emit("member_left", {"sid": request.sid, "username": user["username"]}, to=room_id)

        # optional cleanup if empty
        if not rooms[room_id]["users"]:
            pass  # keep room code & language for persistence; or: rooms.pop(room_id, None)

@socketio.on("disconnect")
def on_disconnect():
    # Find which room(s) this SID belonged to
    for room_id, state in list(rooms.items()):
        if request.sid in state["users"]:
            user = state["users"].pop(request.sid)
            emit("member_left", {"sid": request.sid, "username": user["username"]}, to=room_id)
            # optional: cleanup empty rooms
            # if not state["users"]:
            #     rooms.pop(room_id, None)

if __name__ == "__main__":
    host = os.getenv("HOST", "0.0.0.0")
    port = int(os.getenv("PORT", "5000"))
    # eventlet WSGI server (best for Flask-SocketIO dev)
    socketio.run(app, host=host, port=port)
