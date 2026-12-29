"""Separate alpha.7–9 recorder identities from the reviewed readers of those files.

The first digest in each pair is from 0b25a57a6fb2a41ae76c86ca642dd3ebbe19a24b,
checked against the original reports. The second pins the current file. These
recorders have since changed their prompts, peer protocols, login fixtures or
supported workloads. Only use these identities in the offline historical checks.
Current measurements must bind the drivers they actually use.
"""
from hashlib import sha256
from pathlib import Path


PROFILES = {
    "check_vouchers.py": (
        "91daeda372b975a0f4522a43938c8766ed3a26b39b336589380532db1d7ffa92",
        "6d97c3380bf897cdb80afca6f9ca91dd8502c01416aa7b735d9306c823302ea1",
    ),
    "check_host_cancel.py": (
        "27b929d431fa40ed7951a293febb9470cab5f39e0aed67ec9b12701dbaafce41",
        "1a576a15f766c92df07164e3a2f79b104717f2ad0d168fc15c60bcc78f4344f1",
    ),
    "handbook.py": (
        "afc07131ecf35097fe907113e7ea448be6e981adf9771710f761f67bd756087b",
        "22ec6488b9fbba9d1f50a6dd226af3a42d3f2452607873445a29ca78309612e5",
    ),
    "mcp_messages.py": (
        "c9b94d4b23f6a61518ae6bcc5add797e992696f703411654a3d90b94c3377cea",
        "8c0b44567c965a82f8779b3c9e22c4c9c61697e37328420a0c7c40fbef34b79f",
    ),
    "checkout.py": (
        "746dfe4af841f1369aa7f572b52922dd8806b1d2c50b52d0807c3aec47518289",
        "e485a125e1ee30c6f707120435004bbcc0fed98796e69ffb6466c7487cfb1e7a",
    ),
    "check_mcp_quickstart.py": (
        "498a917dc4c8d0e54cc01ebddbf5e32cb9ff809df141a4df8ace99e7aee5c50f",
        "8de0b5317d7a7ee43bafeae222e299f1b8794a8392d9d4e46fdf20ae814229d1",
    ),
    "bench_grouped.py": (
        "916f9dbc00f050e0709e11ccbbdbc89fafff9fc635636b56c308986b487ee29b",
        "ebb336270436f97d9c5f19ebd7498b38c0213f0a76e790c12f7c6da28a263a16",
    ),
    "bench_welcome.py": (
        "aaa34bd1ad903d61ae051b6997ecefafc935845ef33fa3430a3be9dc8764693d",
        "ef679d53697c5c43b0d30ab69e9b1723dc850a9e69015b6f0b60454e8e7e9ebf",
    ),
    "bench_find_all.py": (
        "e55f6b7719b1a79efac8630c3386c78425d08828ff1c531da5fa8578a23aa20a",
        "63772b7cc2744883fbf5d1aa70d5d72506802a388d6770e20136765b1ac6f297",
    ),
    "check_chat.py": (
        "34db1c1d2d98f4b7294889cbc1d9050b6d83ce075948183fe5ed412040f104ca",
        "ac66201519fdddabd3b77c22093715e3cc762b98265b1766d6ac29a624118957",
    ),
    "bench_peer.py": (
        "d9475988b900a600a7e82debcfc29cf93f4534fe0447e7700dbdadd69f2cf5bf",
        "7573e0428790a90360856bc6a3488016560d93968cc199b171c87d14004da523",
    ),
    "check_chat_flow.py": (
        "c92de2602739c4a781a33a59665038f3672ac8e6670239233f67489c5116358e",
        "ee2c55422bfb6310801cd9dc50ed91289d0f6f9e8aa62f5bf329aa26590aa76a",
    ),
    "repeated_flood.py": (
        "66369b541ca4ce76485c434a33514c76c63239b08dc48b45652e4d67001c0350",
        "41b59ad6a9383486bb7bc3006060a358b359fbcf23179dcca1ac87b0429c9e21",
    ),
    "check_login.py": (
        "19c302ca970c1151532b2e6228506710ecb9a9ccfee8bcc6874e5e8e4680978c",
        "a28e7e9474afdec912da53c6756b85a007bdeea90b7bf91aeff3b179287b2c15",
    ),
    "chatgpt_server.py": (
        "26633ee6edf0df6d704404a8c98ce1c56ce2ad393f193b0b9600202a2f3462f7",
        "6011c888931c291c51da24e4f32428f0f28b8d8397f06d4d94437a2065120def",
    ),
    "peer.py": (
        "572a37382c0b1cfb70ff8f089f42a9d1270a2324ebb512a9d2689bcad526a7ac",
        "dbe827527d3f0f05191ef0d0e5703ea3f7e382ba8abeea07dea44444c937da48",
    ),
}


def _recorded(name, current):
    recorder, reader = PROFILES[name]
    if current != reader:
        raise ValueError("Unreviewed reader for the historical " + name + " records")
    return recorder


def historical_recorder(driver):
    path = driver if isinstance(driver, Path) else Path(driver.__file__)
    return _recorded(path.name, sha256(path.read_bytes()).hexdigest())


def archived_map(current):
    """Take the locally computed map. Preserve all unchanged inputs and full names."""
    return {path: _recorded(Path(path).name, digest) if Path(path).name in PROFILES else digest
            for path, digest in current.items()}
