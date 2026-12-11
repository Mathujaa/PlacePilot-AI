from pathlib import Path
from dotenv import load_dotenv
from app.db import create_db_engine, create_session_factory, init_db, session_scope
from app.importer import import_students_from_csv


def main() -> None:
    load_dotenv()
    engine = create_db_engine()
    init_db(engine)
    session_factory = create_session_factory(engine)

    default_csv = Path(__file__).resolve().parent.parent / "data" / "students.csv"
    with session_scope(session_factory) as session:
        summary = import_students_from_csv(session, default_csv)
        print(
            f"Database initialized. Imported={summary.imported}, "
            f"Skipped={summary.skipped_duplicates}, Errors={len(summary.errors)}"
        )


if __name__ == "__main__":
    main()
