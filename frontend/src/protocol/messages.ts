export type Phase = 'WAITING' | 'WORD_SELECTION' | 'DRAWING' | 'ROUND_END' | 'GAME_OVER' | 'EXPIRED'
export type Point = { x: number; y: number }
export type Player = { id: string; name: string; score: number; connected: boolean }
export type Score = Pick<Player, 'id' | 'name' | 'score'>
export type ChatMessage = { id: string; text: string; player_id: string | null; name: string; system: boolean }
// Several draw/erase segments can belong to the same stroke
export type Stroke = {
  kind: 'draw' | 'erase'; stroke_id: string; start: Point; end: Point; width: number; color: string
}
export type Operation = Stroke | { kind: 'undo'; stroke_id: string }
// Server assigns the sequence number, elapsed time and ink cost
export type DrawingEvent = Operation & { action_id: string; seq: number; elapsed_ms: number; cost: number; ink: number }
// Include game and round IDs so old actions can be rejected
export type RoundRef = { game_id: string; round_id: string }
export type Session = { room_code: string; token: string; player_id: string }
export type RoomState = {
  type: 'room_state' | 'state_sync'; room_code: string; game_id: string | null; round_id: string | null
  version: number; phase: Phase; host_id: string | null; players: Player[]
  deadline: number | null; server_time: number; expires_at: number
  round_number: number; total_rounds: number; artist_id: string | null
  ink: number; ink_allowance: number; guessed_ids: string[]; participating: boolean
  chat: ChatMessage[]; word_options: string[] | null; word: string | null
  // Full drawing history is only included when syncing
  final_scores: Score[]; events?: DrawingEvent[]
}
export type ReplayRound = {
  id: string; number: number; artist: string; word: string; events: DrawingEvent[]
  ink: number; duration_ms: number
}
// Messages sent from the browser to the backend
export type ClientAction =
  | { type: 'authenticate'; token: string }
  | { type: 'start_game' | 'request_sync' | 'leave_room' }
  | (RoundRef & { type: 'select_word'; word: string })
  | (RoundRef & Omit<Stroke, 'kind'> & { type: 'draw' | 'erase'; action_id: string })
  | (RoundRef & { type: 'end_stroke'; stroke_id: string })
  | (RoundRef & { type: 'undo'; action_id: string })
  | (RoundRef & { type: 'submit_guess'; text: string })
  | { type: 'send_chat'; text: string }
  | { type: 'request_replay'; game_id: string }

// Messages sent from the backend to the browser
export type ServerEvent =
  | RoomState
  | { type: 'authenticated'; room_code: string; player_id: string }
  | { type: 'drawing_event'; round_id: string; event: DrawingEvent; ink: number }
  | { type: 'drawing_rejected'; round_id: string; action_id: string; code: string; message: string; ink: number }
  | { type: 'guess_close'; text: string }
  | { type: 'replay_data'; rounds: ReplayRound[]; final_scores: Score[] }
  | { type: 'room_expired'; room_code: string }
  | { type: 'error'; code: string; message: string }
