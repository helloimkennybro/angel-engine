"""Shared backend contract."""


class BackendError(RuntimeError):
    pass


class Backend:
    def __init__(self):
        self.loaded = False
        self.error = None

    def load(self):
        raise NotImplementedError

    def stream_chat(self, messages, params):
        raise NotImplementedError

    def unload(self):
        self.loaded = False

    @property
    def status(self):
        return {'loaded': self.loaded, 'error': self.error}

