# AMI sample attribution

The recordings and human annotations come from the **AMI Meeting Corpus**,
created by the AMI Consortium. Credit: J. Carletta, S. Ashby, S. Bourban,
M. Flynn, M. Guillemot, T. Hain, J. Kadlec, V. Karaiskos, W. Kraaij,
M. Kronenthal, et al., *The AMI Meeting Corpus: A Pre-announcement*,
International Workshop on Machine Learning for Multimodal Interaction,
2006, pp. 28–39.

- Corpus and original material: https://groups.inf.ed.ac.uk/ami/corpus/
- Corpus license notice: https://groups.inf.ed.ac.uk/ami/corpus/license.shtml
- **Creative Commons Attribution 4.0 International (CC BY 4.0):**
  https://creativecommons.org/licenses/by/4.0/
- License terms and warranty disclaimer:
  https://creativecommons.org/licenses/by/4.0/legalcode

The corpus and its annotations are supplied under CC BY 4.0. Retain this
attribution and the license links when sharing the samples. The license's
disclaimer of warranties applies. Inclusion does not imply endorsement of
this sample application by the AMI Consortium.

## Changes to the original material

Audio is cropped from the first microphone of Array 1 (`Array1-01.wav`).
The PCM samples, channel, sample rate, gain, and speed are unchanged. The
four eight-minute files match the frozen inputs used by the cookbook's
executed harness. The 16-second file is the exact worked-example clip.

Reference JSON files are derived from AMI human word/utterance XML and the
word-only RTTM setup below. Words are grouped into annotated utterances,
speech intervals are cropped, and timestamps are shifted to start at zero
for each WAV. Words crossing a crop boundary are retained in full. No model
transcript is used as ground truth. Source URLs, offsets, and hashes are in
[manifest.json](manifest.json).

## Diarization reference setup

The word-only RTTM references come from the BUT Speech@FIT AMI diarization
setup, via the pyannote fork:
https://github.com/pyannote/AMI-diarization-setup

Credit: F. Landini, J. Profant, M. Diez, and L. Burget,
*Bayesian HMM clustering of x-vector sequences (VBx) in speaker diarization:
theory, implementation and analysis on standard tasks*.

The setup repository carries the Apache License 2.0, retained in
[AMI-diarization-setup-LICENSE.txt](AMI-diarization-setup-LICENSE.txt).
The underlying AMI corpus and annotations retain the CC BY 4.0 terms above.
These notices describe the bundled data and reference setup, not the license
of the application's dependencies.
