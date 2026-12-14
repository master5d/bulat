from datetime import date

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from bulat.api.deps import S, human_action
from bulat.demo.reset import reset_in_session
from bulat.journal import Actor

router = APIRouter()


@router.post("/demo/reset", status_code=202)
def post_reset(s: Session = S, actor: Actor = Depends(human_action("demo.reset"))):
    reset_in_session(s, actor, today=date.today())
    return Response(status_code=202)
