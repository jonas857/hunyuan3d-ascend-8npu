# Optional WebUI samples

The public repository intentionally contains no sample images.

To enable the sample strip in the WebUI:

1. Add your own PNG files here, for example `001.png` and `002.png`.
2. Edit `webui/static/index.html` and set:

```js
const SAMPLES = ['001', '002'];
```

The strip is hidden automatically when `SAMPLES` is empty.
