from time import monotonic

from django.conf import settings
from django.core.management import call_command
from django.core.management.commands.runserver import Command as RunServer
from django.core.servers.basehttp import WSGIRequestHandler, WSGIServer


class RequestStream:
    def __init__(self, handler):
        self.handler = handler
        self.stream = handler.rfile
        self.timed_out = False

    def read(self, size=-1):
        if self.timed_out:
            return b""
        # Django пытается дочитать тело даже после ответа 413.
        max_size = settings.DATA_UPLOAD_MAX_MEMORY_SIZE
        if size > max_size:
            self.handler.close_connection = True
            return b""
        if size < 0:
            size = max_size

        connection = self.handler.connection
        timeout = settings.REQUEST_TIMEOUT
        deadline = monotonic() + timeout
        data = bytearray()
        try:
            while len(data) < size:
                remaining = deadline - monotonic()
                if remaining <= 0:
                    raise TimeoutError("Не удалось вовремя получить тело запроса")
                connection.settimeout(remaining)
                chunk = self.stream.read1(size - len(data))
                if not chunk:
                    break
                data.extend(chunk)
        except TimeoutError:
            self.timed_out = True
            self.handler.close_connection = True
            raise
        finally:
            connection.settimeout(timeout)

        return bytes(data)

    def readline(self, size=-1):
        if self.timed_out:
            return b""
        return self.stream.readline(size)

    def close(self):
        self.stream.close()


class TimeoutRequestHandler(WSGIRequestHandler):
    def setup(self):
        super().setup()
        self.rfile = RequestStream(self)

    def handle(self):
        try:
            super().handle()
        except TimeoutError:
            self.close_connection = True


class TimeoutWSGIServer(WSGIServer):
    def __init__(self, address, handler, **kwargs):
        super().__init__(address, TimeoutRequestHandler, **kwargs)

    def get_request(self):
        connection, address = super().get_request()
        connection.settimeout(settings.REQUEST_TIMEOUT)
        return connection, address


class Command(RunServer):
    server_cls = TimeoutWSGIServer

    def inner_run(self, *args, **options):
        call_command("migrate", interactive=False, verbosity=options["verbosity"])
        return super().inner_run(*args, **options)
