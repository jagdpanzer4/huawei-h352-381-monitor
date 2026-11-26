import uvicorn

from huawei_monitor.api import create_app


app = create_app()


def run() -> None:
    uvicorn.run(app, access_log=False)


if __name__ == "__main__":
    run()
