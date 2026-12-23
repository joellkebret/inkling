# Inkling

Inkling is a multiplayer drawing game for 2–5 friends. Take turns drawing a word and guessing what everyone else is drawing. Each round gives you a random supply of 10,000 to 20,000 ink, so every stroke counts. Ink usage depends on stroke length, regardless of brush thickness. The game picks from 300 words without repeating any within a game.

Check it out :) - [inkling](https://inkling-livid.vercel.app)

# Inspiration

I was reminiscing about my computer science classes in high school. Once my friends and I had finished our work, we had free rein to do whatever we wanted on the computers. We chose to play skribbl.io.

I built Inkling to learn more about real-time multiplayer games, WebSockets, and managing shared game state.

*Figure 1: Screenshot from skribbl.io*
<img width="1690" height="797" alt="image" src="https://github.com/user-attachments/assets/7d5c59e7-43b3-4d37-add5-21d32ff62a1a" />



## Tech stack

- React, TypeScript, and HTML Canvas
- Python, FastAPI and WebSockets
- Docker

## Architecture
*Figure 2: Inkling architecture*
![Inkling architecture](docs/architecture.png)

The backend handles timers, scoring and ink costs. Players send drawing events and guesses through WebSockets, and the frontend renders accepted strokes onto the canvas.

Game data lives in memory, so restarting the backend ends active games.

## Benchmarks

An 80-second local Locust test used one Uvicorn worker and four load-generator workers. Each game had four players, with the artist drawing five segments per second and each guesser submitting a guess every five seconds. All 113 games drew concurrently for about 55 seconds.

| Metric | Result |
| --- | ---: |
| Concurrent games | 113 |
| Concurrent WebSocket clients | 452 |
| Drawing broadcasts per second at full load | ~560 |
| Drawing broadcast p95 latency | 16 ms |
| Guess broadcast p95 latency | 24 ms |
| Peak sampled drawing p95 at full load | 72 ms |
| Failed operations | 0 / 44,563 |
