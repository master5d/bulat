from datetime import datetime

from fastapi import APIRouter, Depends, Response
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError
from sqlalchemy.orm import Session

from bulat.api.deps import Principal, current_principal, get_session, now
from bulat.services import decisions as service

router = APIRouter()
S = Depends(get_session, scope="function")


@router.post("/agent/actions/{name}")
def post_agent_action(name: str, body: service.AgentActionInput, response: Response,
                      principal: Principal = current_principal, session: Session = S,
                      at: datetime = Depends(now)):
    # Единственный изменяющий путь агента: реестр, ступень и рамка проверяются здесь, на сервере (D3).
    try:
        status, content = service.run_agent_action(session, principal, name, body, now=at)
    except ValidationError as exc:
        # Ошибка разбора payload — та же форма 422, что у тела запроса; присланные значения обработчик отбрасывает.
        raise RequestValidationError(
            [{**error, "loc": ("body", "payload", *error["loc"])} for error in exc.errors()]
        ) from None
    response.status_code = status
    return content
