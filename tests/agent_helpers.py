"""Общие помощники тестов агентов: транспорт поверх TestClient, запись вызовов и подставная модель."""


class ApiTransport:
    # Транспорт поверх TestClient: тот же префикс /api/v1, что у ApiClient (Ruling R12).
    def __init__(self, client):
        self.client = client

    def request(self, method, path, *, params=None, body=None):
        response = self.client.request(method, "/api/v1" + path, params=params, json=body)
        return response.status_code, response.json()


class RecordingTransport:
    # Пишет каждый вызов (метод, путь, тело) и отдаёт ответы внутреннего транспорта.
    def __init__(self, inner):
        self.inner = inner
        self.calls: list[tuple[str, str, dict | None]] = []

    def request(self, method, path, *, params=None, body=None):
        self.calls.append((method, path, body))
        return self.inner.request(method, path, params=params, body=body)


class FakeModel:
    # Модель без сети: пишет полученные messages и отдаёт ответы по очереди; исключение в списке — бросает.
    def __init__(self, answers):
        self.answers = list(answers)
        self.messages: list[dict] = []

    def complete_json(self, messages):
        self.messages.extend(messages)
        if not self.answers:
            raise AssertionError("FakeModel: ответы кончились")
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer
