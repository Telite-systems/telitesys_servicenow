from . import core


def register_web(app):
    app.before_request(core.begin_request)
    app.after_request(core.finish_request)
    app.teardown_request(core.end_request)
    core.register_errors(app)
    from . import (
        auth,
        customers,
        data,
        extras,
        finance,
        main,
        platform,
        public,
        sales,
        service,
        settings,
        stock,
        view,
    )

    view.register(app)
    for module in (auth, platform, main, service, customers, finance, stock, sales, extras, data, settings, public):
        for bp in module.blueprints:
            app.register_blueprint(bp)
