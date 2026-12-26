"""What the tests of the business kit see of its inside. A product cannot: the kit refuses every file but its own."""
from omni_prod.business_kit import business_kit as K


class Inside:
    """The kit (or a store) with its private names, to read and to replace."""

    __slots__ = ('_of',)
    __dict__ = property(lambda self: object.__getattribute__(self._of, '__dict__'))      # mock.patch.object looks in it

    def __init__(self, of):
        object.__setattr__(self, '_of', of)

    def __getattr__(self, name):
        return object.__getattribute__(self._of, name)

    def __setattr__(self, name, value):
        object.__setattr__(self._of, name, value)

    def __delattr__(self, name):
        object.__delattr__(self._of, name)


def as_the_kit(code, **names):
    """Runs one expression as a line of the kit's own file: it may open the database."""
    return eval(code, vars(K), names)


def database(path, **how):
    return as_the_kit('sqlite3.connect(path, **how)', path=str(path), how=how)


def store_of(kit, headers):
    """The store of a request with these headers, as if `kit.handle` had seen it. Any thread may use it, as the tests do."""
    Inside(kit)._now.headers = headers
    return kit.store(headers)
