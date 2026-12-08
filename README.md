# XV Guild Glory Bot OB55

Private, single-owner **Android Material You Admin Dashboard** & **OB55 Battle Royale Guild Glory Engine**.

## Project Structure

```text
XV-Guild-Glory-Bot-Ob55/
├── app.py                        # Clean application entry point
├── requirements.txt              # Python dependencies
├── README.md                     # Documentation
└── src/
    ├── paths.py                  # Centralized directory & data-storage paths
    ├── server.py                 # AIOHTTP Admin Web Server & REST APIs
    ├── core/
    │   ├── br_engine.py          # OB55 Battle Royale TCP/UDP squad & match engine
    │   └── guest_generator.py    # Multi-region Free Fire guest account generator
    ├── proto/
    │   ├── thunderFF_pb2.py      # Login & matchmaking protobuf definitions
    │   ├── StartMatch_pb2.py     # UDP match start protobuf definitions
    │   ├── infoClan_pb2.py       # Live guild/clan info protobuf definitions
    │   ├── reqClan_pb2.py        # Clan join request protobuf definitions
    │   └── message_ids.py        # Free Fire packet command ID registry
    └── web/
        ├── assets/
        │   └── guild-emblem.png  # Custom XV Guild Glory app icon & emblem
        └── templates/
            ├── login.html        # One-time Admin registration & unlock screen
            ├── dashboard.html    # Android Material You Admin Dashboard
            └── index.html        # Live worker telemetry & engine log console
```

*(Runtime state, token caches, admin credentials, and active squad JSONs are automatically stored inside `data/` at runtime and excluded from Git.)*

## Quick Start

```bash
pip install -r requirements.txt
python app.py
```

Open `http://localhost:20000` in your browser to register your master **Admin Email & Password** on first launch.
