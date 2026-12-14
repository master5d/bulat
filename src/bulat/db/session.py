from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from bulat import journal


class BulatSession(Session):
    pass


journal.install(BulatSession)


def make_session_factory(url: str) -> sessionmaker[BulatSession]:
    # Параметры SQL (хэши паролей и токенов) не попадают в текст исключений и в логи.
    return sessionmaker(bind=create_engine(url, hide_parameters=True), class_=BulatSession)
