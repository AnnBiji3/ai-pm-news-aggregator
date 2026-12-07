from app import models  # noqa: F401  (loads the tables so Base knows about them)
from app.database import Base, engine


def main() -> None:
    Base.metadata.create_all(engine)
    print("Tables are ready: sources, articles")


if __name__ == "__main__":
    main()