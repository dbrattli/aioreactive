from aioreactive.testing import VirtualTimeEventLoop


def pytest_asyncio_loop_factories(config, item):
    return {"virtual_time": VirtualTimeEventLoop}
