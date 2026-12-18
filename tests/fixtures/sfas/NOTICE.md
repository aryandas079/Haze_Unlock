# Test images

`image_F1.jpg`, `image_F2.jpg` and `image_T1.jpg` are the sample images from
[minivision-ai/Silent-Face-Anti-Spoofing](https://github.com/minivision-ai/Silent-Face-Anti-Spoofing)
(`images/sample/`, commit b6d5f04), distributed under the Apache License 2.0. They are used unchanged
as regression fixtures for the converted MiniFASNet models: F1 and F2 are presentation attacks
(labelled "fake" by the original project) and T1 is a genuine face.

Three images prove only that the conversion and preprocessing match the reference project.
They say nothing about real-world spoof resistance; see docs/BENCHMARKS.md.
