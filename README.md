# Inkling

Inkling is a multiplayer drawing game for 2–5 friends. Take turns drawing a word and guessing what everyone else is drawing. Each round gives you a random supply of 10,000 to 20,000 ink, so every stroke counts. Ink usage depends on stroke length, regardless of brush thickness. The game picks from 300 words without repeating any within a game.

# Inspiration

I was reminiscing about my computer science classes in high school. Once my friends and I had finished our work, we had free rein to do whatever we wanted on the computers. We chose to play skribbl.io.

I built Inkling to learn more about real-time multiplayer games, WebSockets, and managing shared game state.

*Figure 1: Screenshot from skribbl.io*:
<img width="1666" height="842" alt="image" src="https://github.com/user-attachments/assets/5783024d-0dc1-4703-a64f-83df79843101" />


## Tech stack

- React, TypeScript, and HTML Canvas
- Python, FastAPI and WebSockets
- Docker

## Architecture

![Inkling architecture](docs/architecture.png)

The backend handles timers, scoring and ink costs. Players send drawing events and guesses through WebSockets, and the frontend renders accepted strokes onto the canvas.

Game data lives in memory, so restarting the backend ends active games.

## What's next
- Benchmark drawing latency and concurrent games.
