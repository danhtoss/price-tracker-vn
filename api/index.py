from pathlib import Path
import sys

from werkzeug.middleware.dispatcher import DispatcherMiddleware
from werkzeug.middleware.proxy_fix import ProxyFix

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app import create_app  # noqa: E402
from mock_store.app import app as mock_store_app  # noqa: E402

main_app = create_app(start_background_scheduler=False)
# Bọc ProxyFix để nhận đúng scheme HTTPS/host phía sau proxy Vercel,
# và gắn MockStore tại /mock-store trong cùng một Flask deployment.
main_app.wsgi_app = ProxyFix(
    DispatcherMiddleware(
        main_app.wsgi_app,
        {"/mock-store": mock_store_app},
    ),
    x_proto=1,
    x_host=1,
)

# Giữ biến `app` là Flask instance để Vercel nhận diện framework chuẩn
app = main_app
