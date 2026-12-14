from dotenv import load_dotenv

from app.core.sentry import init_sentry

load_dotenv()
init_sentry("api")

from app.core.app_factory import create_app

app = create_app()
