# fdvl_control.py
"""
Timer and stopwatch from the setup page's Control section (USB data port):
    {"command": "timer", "action": "start", "seconds": 1500}   start (or restart) and show the timer
    {"command": "timer", "action": "pause" | "resume" | "stop"}  stop = cancel (back to the clock if shown)
    {"command": "stopwatch", "action": "start" | "stop" | "reset"}  and show the stopwatch
    {"command": "show", "screen": "clock" | "timer" | "stopwatch"}  only changes what is shown
Every reply carries control_state(): what is shown, and the timer's and stopwatch's state (the page
shows it as text, also while the clock shows the time).
"""


def control_state(screen_handler, timer, stopwatch):
    return {"screen": screen_handler.current_screen.NAME, "timer": timer.state(), "stopwatch": stopwatch.state()}


def add_control_commands(settings_manager, screen_handler, clock, timer, stopwatch):
    def show(screen):
        screen_handler.current_screen = screen

    def state():
        return control_state(screen_handler, timer, stopwatch)

    def timer_cmd(data):
        action = data.get("action")
        if action == "start":
            sec = data.get("seconds")
            if isinstance(sec, bool) or not isinstance(sec, int) or not 1 <= sec <= timer.MAX_SECONDS:
                raise ValueError("seconds must be 1-{}".format(timer.MAX_SECONDS))
            timer.start(sec)
            show(timer)
        elif action == "pause":
            timer.pause()
        elif action == "resume":
            timer.resume()
            show(timer)
        elif action == "stop":
            timer.stop()
            if screen_handler.current_screen is timer:
                show(clock)
        else:
            raise ValueError("action must be start, pause, resume or stop")
        return state()

    def stopwatch_cmd(data):
        action = data.get("action")
        if action == "start":
            stopwatch.start()
        elif action == "stop":
            stopwatch.stop()
        elif action == "reset":
            stopwatch.reset()
        else:
            raise ValueError("action must be start, stop or reset")
        show(stopwatch)
        return state()

    def show_cmd(data):
        name = data.get("screen")
        screens = {"clock": clock, "timer": timer, "stopwatch": stopwatch}
        if name not in screens:
            raise ValueError("screen must be clock, timer or stopwatch")
        if name == "timer" and timer.state()["state"] == "off":
            raise ValueError("no timer is set")
        if name == "stopwatch" and not stopwatch.started:
            stopwatch.switch_to()
        show(screens[name])
        return state()

    settings_manager.add_command("timer", timer_cmd)
    settings_manager.add_command("stopwatch", stopwatch_cmd)
    settings_manager.add_command("show", show_cmd)
