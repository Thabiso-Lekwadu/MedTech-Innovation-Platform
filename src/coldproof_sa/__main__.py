"""Entry point so `python -m coldproof_sa` runs the project.

`uv run kedro run` is the normal path; this exists so the project is runnable
without the kedro CLI on PATH.
"""
from pathlib import Path


def main() -> None:
    from kedro.framework.project import configure_project
    from kedro.framework.session import KedroSession

    package_name = "coldproof_sa"
    configure_project(package_name)
    project_path = Path(__file__).resolve().parents[2]
    with KedroSession.create(project_path=project_path) as session:
        session.run()


if __name__ == "__main__":
    main()
