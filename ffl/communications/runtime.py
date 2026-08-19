"""Runtime connection boundary for the Fortune communications lane."""

from contextlib import contextmanager

from ffl.persistence.database import open_connection


@contextmanager
def communication_connection(request):
    """Use the dedicated communications role when one is configured.

    Local previews and existing tests keep using the request connection.  A
    production deployment can give webhook and worker traffic a separate,
    least-privilege PostgreSQL login through ``FFL_COMMUNICATION_DATABASE_URL``.
    """

    target = request.app.state.communication_database_target
    if target == request.app.state.database_target:
        yield getattr(request.state, "conn", request.app.state.conn)
        return

    connection = open_connection(target, check_same_thread=False)
    try:
        yield connection
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()
