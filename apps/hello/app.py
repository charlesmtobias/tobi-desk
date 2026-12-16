"""Hello: a minimal example app.

Shows which controls are held, the last few presses, and the last touch.
Copy this folder to start a new app. The launcher finds it automatically.

Conventions an app follows:
  * Lives in apps/<folder>/app.py and is run as its own process.
  * Sets NAME near the top (this is the label under its icon). It can also set
    ICON and ICON_COLOR to choose its icon; see launcher.py.
  * Gets the screen from hardware.open_screen() and the buttons from
    hardware.Controls(). Never touches GPIO directly.
  * Uses theme.py for the shared light look (games are free to ignore it).
  * Holding A + B for 1.5 seconds quits it (built into Controls).
  * On a laptop (no GPIO), ESC quits.
"""

NAME = "Hello"

import pygame

import hardware
import theme


def main():
    screen = hardware.open_screen("Hello")
    controls = hardware.Controls()
    clock = pygame.time.Clock()

    w, h = screen.get_size()
    background = theme.background((w, h))
    big = theme.font(int(h * 0.10), bold=True)
    small = theme.font(int(h * 0.050))

    history = []
    last_touch = None

    running = True
    while running:
        for name in controls.get_events():
            history = (history + [name])[-6:]
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                running = False
            elif event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                running = False
            elif event.type == pygame.MOUSEBUTTONDOWN:
                last_touch = event.pos

        screen.blit(background, (0, 0))
        screen.blit(big.render("Hello", True, theme.TEXT), (int(w * 0.05), int(h * 0.05)))

        # Held state: a filled dot for each control that is down right now.
        step = (w - int(w * 0.10)) // len(hardware.PINS)
        x = int(w * 0.05)
        for name in hardware.PINS:
            held = controls.is_down(name)
            center = (x + step // 2, int(h * 0.34))
            pygame.draw.circle(screen, theme.ACCENT if held else theme.TRACK, center, int(h * 0.04))
            label = small.render(name, True, theme.TEXT if held else theme.DIM)
            screen.blit(label, (center[0] - label.get_width() // 2, center[1] + int(h * 0.07)))
            x += step

        text = "Recent: " + "  ".join(history) if history else "Press a button..."
        screen.blit(small.render(text, True, theme.TEXT), (int(w * 0.05), int(h * 0.58)))
        touch = "Touch: %d, %d" % last_touch if last_touch else "Touch: tap the screen"
        screen.blit(small.render(touch, True, theme.DIM), (int(w * 0.05), int(h * 0.68)))
        hint = "Hold A + B for 1.5 seconds to return to the menu"
        screen.blit(small.render(hint, True, theme.DIM), (int(w * 0.05), int(h * 0.88)))

        pygame.display.flip()
        clock.tick(30)

    controls.close()
    pygame.quit()


if __name__ == "__main__":
    main()
