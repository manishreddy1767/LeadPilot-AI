from src.database import create_db_engine, init_db


if __name__ == "__main__":
    engine = create_db_engine()
    try:
        init_db(engine)
    finally:
        engine.dispose()
