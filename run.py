import os
from app import create_app

app = create_app()

if __name__ == "__main__":
    # Tránh khởi tạo 2 lần scheduler khi bật Flask reloader trong chế độ debug
    use_reloader = False
    port = int(os.getenv("PORT", app.config.get("PORT", 5000)))
    app.run(host="0.0.0.0", port=port, debug=app.config.get("DEBUG", True), use_reloader=use_reloader)
