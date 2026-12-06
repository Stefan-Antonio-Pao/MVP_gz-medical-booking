from app import create_app


app = create_app()


if __name__ == "__main__":
    from waitress import serve

    serve(
        app,
        host=app.config["SERVER_HOST"],
        port=app.config["SERVER_PORT"],
        threads=app.config["SERVER_THREADS"],
    )

