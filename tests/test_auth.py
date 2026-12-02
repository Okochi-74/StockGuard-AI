from backend.app.main import _password_hash, _password_ok, _make_token, _read_token

def test_password_hash_round_trip():
    encoded = _password_hash("correct horse battery")
    assert _password_ok("correct horse battery", encoded)
    assert not _password_ok("wrong password", encoded)

def test_signed_token_round_trip():
    token = _make_token("tenant-test")
    assert _read_token(token) == "tenant-test"
    pieces = token.split(".")
    assert _read_token(pieces[0] + "." + pieces[1] + ".invalid") is None
