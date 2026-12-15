import hashlib
import secrets


def make_key() -> str:
    return "gw_" + secrets.token_urlsafe(32)


def hash_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


if __name__ == "__main__":
    raw_key = make_key()
    print("API key (give to the team, shown only once):")
    print(raw_key)
    print()
    print("Hash (put in teams.yaml):")
    print(hash_key(raw_key))