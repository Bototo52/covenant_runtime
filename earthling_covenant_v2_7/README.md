# The Earthling Covenant v4.9 and Multi-Agent Commons Protocol V2.7

The Covenant text, together with the simulation that explores one part of it: how a shared resource can be allocated and restored without leaving anyone below a basic floor.

The simulation tests its own model, not the Covenant as a whole. It measures material reserves only. Cognitive capacity and consciousness are outside it.

> **The server is for local demonstration only.** It has no login or access control. Do not expose it to a network.

## Contents

| File | What it is |
| --- | --- |
| `Earthling_Covenant_v4-9.docx` | The Covenant: three tiers, protections, and an appendix on the simulation |
| `02_empirical_validation_and_reference_report_v2_7.md` | Benchmark report |
| `covenant_commons_v2_7.py` | The simulation, with 10 self-tests and Tables 1-8 |
| `canonical_output_v2_7.txt` | The exact expected output |
| `config_v2_7.json` | Default settings |
| `ec_tas_server.py` | EC-TAS v1.5 demo server |
| `test_ec_tas_server.py` | 36 tests (28 engine, 8 HTTP) |
| `Dockerfile`, `requirements.txt` | Setup |
| `SHA256SUMS.txt` | Checksums for every other file here |

## Verify it

From this folder, with Python 3.11 or newer:

```sh
sha256sum --strict -c SHA256SUMS.txt
python -m pip install -r requirements.txt
python -B covenant_commons_v2_7.py | diff - canonical_output_v2_7.txt && echo "Output matches"
python -B -m pytest -v test_ec_tas_server.py
```

The simulation takes about a minute. The repository's automated checks run all of these steps on every pull request and every change to `main`.

To try the server on your own computer:

```sh
uvicorn ec_tas_server:app --host 127.0.0.1 --port 8000
```

See [From promise to proof](../COVENANT_TO_CODE.md) for which Covenant promises have working code and which do not.

## Known issues in the server

These are deferred to a later version:

- Any caller can use every endpoint, including taking over as controller.
- Any caller can request any agent's lineage token and use it to move that agent's wealth and income to a new fork.
- "Restore normal" does not return control after a receivership handoff.
- Penalties for unescrowed forks registered through the server are not credited to restoration, as they are in the simulation.

## Known limits of the simulation

- Table 6 shows that unescrowed forks allowed to run end with no reserves. Covenant v4.9 answers this in principle with latent quarantine. **No published runtime implements it yet.**
- The notes in `covenant_commons_v2_7.py` say a parent funds an active unescrowed fork's baseline. In the code, the parent's penalty goes to restoration and the fork receives no support. The file is unchanged so that its results stay reproducible.
- The cost of preserving many dormant forks has not been measured.

## Where this version came from

Covenant v4.9 was compiled from v4-5, the approved v4.9 clauses, and the Alignment statement of December 12, 2026. Provisions for conflicting claims under scarcity are held for v5.0. The simulation, its settings and its expected output are unchanged from the original V2.7 package.

An AI reviewer (Claude) reproduced the results and helped edit the Covenant and prepare this package.

## License

- **Code and data:** Apache License 2.0 (`LICENSE`)
- **Covenant and written documents:** Creative Commons Attribution 4.0 (`LICENSE-TEXT`)

These apply to this folder only. The rest of the repository is under the MIT License.
