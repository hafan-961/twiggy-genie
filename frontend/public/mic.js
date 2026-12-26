// Hands on what the microphone hears, as it comes. See src/talk/useTalk.ts.
class Mic extends AudioWorkletProcessor {
  process([input]) {
    if (input[0]) this.port.postMessage(input[0].slice())
    return true
  }
}
registerProcessor('mic', Mic)
