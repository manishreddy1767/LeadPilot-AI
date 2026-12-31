# AI coding-assistance disclosure

**OpenAI Codex** assisted with repository inspection, Python implementation, prompt drafting, synthetic examples, tests, debugging, evaluation scripts, report generation and submission documentation. It also ran commands to verify changes and prepare Git commits. The project owner supplied the requirements and constraints.

**Gemini** serves a separate role in the application. It returns structured qualification fields for eligible text. The [scoring](../src/services/scoring.py) and [routing](../src/services/routing.py) services make decisions in Python. Offline tests and the scripted benchmark use mock responses.

The [live comparison](../evaluation/reports/live.md) and [regression](../evaluation/reports/regression.md) use Gemini on synthetic inputs. The [offline report](../evaluation/reports/simulated.md) measures behavior under scripted responses. All three are distinct from real customer outcomes.

Verification includes automated tests, checks against saved case records and review of remaining discrepancies. No independent human validation of every generated line, synthetic label or routing decision is claimed.
