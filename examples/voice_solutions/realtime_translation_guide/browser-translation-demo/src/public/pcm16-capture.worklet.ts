// These globals are supplied by the audio worklet scope, outside the window.
declare const sampleRate: number;
declare class AudioWorkletProcessor {
  readonly port: MessagePort;
}
declare function registerProcessor(name: string, processor: typeof Pcm16CaptureProcessor): void;

class Pcm16CaptureProcessor extends AudioWorkletProcessor {
  readonly targetSampleRate: number;

  constructor(options: { processorOptions?: { targetSampleRate?: number } }) {
    super();
    this.targetSampleRate = options.processorOptions?.targetSampleRate ?? 24000;
  }

  process(inputs: Float32Array[][]) {
    const input = inputs[0]?.[0];
    if (!input || input.length === 0) {
      return true;
    }

    const resampled =
      sampleRate === this.targetSampleRate
        ? input
        : resampleLinear(input, sampleRate, this.targetSampleRate);
    const pcm = floatToPcm16(resampled);
    this.port.postMessage(
      {
        type: "pcm16",
        buffer: pcm.buffer,
        rms: rms(input),
      },
      [pcm.buffer],
    );

    return true;
  }
}

function resampleLinear(input: Float32Array, sourceRate: number, targetRate: number) {
  const ratio = sourceRate / targetRate;
  const outputLength = Math.max(1, Math.round(input.length / ratio));
  const output = new Float32Array(outputLength);

  for (let i = 0; i < outputLength; i += 1) {
    const sourceIndex = i * ratio;
    const leftIndex = Math.floor(sourceIndex);
    const rightIndex = Math.min(leftIndex + 1, input.length - 1);
    const weight = sourceIndex - leftIndex;
    output[i] = input[leftIndex] * (1 - weight) + input[rightIndex] * weight;
  }

  return output;
}

function floatToPcm16(input: Float32Array) {
  const output = new Int16Array(input.length);
  for (let i = 0; i < input.length; i += 1) {
    const sample = Math.max(-1, Math.min(1, input[i]));
    output[i] = sample < 0 ? sample * 0x8000 : sample * 0x7fff;
  }
  return output;
}

function rms(input: Float32Array) {
  let sum = 0;
  for (let i = 0; i < input.length; i += 1) {
    sum += input[i] * input[i];
  }
  return Math.sqrt(sum / input.length);
}

registerProcessor("pcm16-capture", Pcm16CaptureProcessor);
