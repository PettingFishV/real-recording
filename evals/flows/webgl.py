"""A page that a CPU draws at some 20 fps."""
URL = "../apps/webgl/index.html"


def perform(ui):
    page = ui.page
    ui.read()
    ui.click(page.locator("#b"))
    ui.wait_until(lambda: page.locator("#s").inner_text() == "started")
    ui.mark("started")
    ui.move((900, 600))
    ui.move((200, 600))
    ui.read(2.4, 2.8)  # over 5 s with any seed: a slow machine needs more than one
