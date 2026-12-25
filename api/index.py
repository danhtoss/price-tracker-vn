from pathlib import Path
import sys

from werkzeug.middleware.proxy_fix import ProxyFix

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app import create_app  # noqa: E402

main_app = create_app(start_background_scheduler=False)
main_app.wsgi_app = ProxyFix(main_app.wsgi_app, x_proto=1, x_host=1)

# Giữ biến `app` là Flask instance để Vercel nhận diện framework chuẩn
app = main_app
