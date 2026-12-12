from fdvl_screens import Screen
from fdvl_buttons import ButtonEvent

class ScreenHandler:
    """
    Handles all the screens and transitions between them
    """
    def __init__(self, screens: list[Screen], transition_rules: dict[Screen, dict[ButtonEvent, Screen]]):
        self.screens = screens
        self.transition_rules = transition_rules
        self.current_screen = screens[0]

    def render_current_screen(self):
        self.current_screen.render()

    def update(self):
        for s in self.screens:
            focus = s.update()
            if focus:
                self.current_screen = s

    def handle_button_input(self, events: list[ButtonEvent]):
        """
        The ScreenHandler gets all button inputs initially. First we resolve
        any events we have in the screen handler (we prioritize the actions
        of switching between screens). If there is no transition defined,
        we pass the button event to the current screen, so it can handle it.

        For example we have an UP event, first the screen handler checks that
        we shouldn't transition to another screen, if not, it passes the event
        to the current screen.
        """
        for event in events:
            self._handle_event(event)

    def _handle_event(self, event: ButtonEvent):
        screen_rules = self.transition_rules.get(self.current_screen, {})

        for rule, new_screen in screen_rules.items():
            if rule == event:
                self.current_screen = new_screen
                new_screen.switch_to()
                return

        # then we pass on the event to the screen
        self.current_screen.handle_button_input([event])
