"""Transformers fallback for compact safetensors checkpoints."""

from .base import Backend, BackendError


class TransformersBackend(Backend):
    def __init__(self, model_path, device='auto'):
        super().__init__()
        self.model_path, self.device = model_path, device
        self.model = self.tokenizer = None

    def load(self):
        try:
            import torch
            from transformers import AutoModelForCausalLM, AutoTokenizer
        except ImportError as exc:
            raise BackendError('Transformers fallback needs the installed torch and transformers packages.') from exc
        if self.device == 'auto':
            device = 'cuda' if torch.cuda.is_available() else 'mps' if (
                hasattr(torch.backends, 'mps') and torch.backends.mps.is_available()) else 'cpu'
        else:
            device = self.device
        try:
            self.tokenizer = AutoTokenizer.from_pretrained(self.model_path, local_files_only=True)
            self.model = AutoModelForCausalLM.from_pretrained(
                self.model_path, local_files_only=True, torch_dtype='auto',
                low_cpu_mem_usage=True).to(device)
            self.loaded = True
            return self.status
        except Exception as exc:
            raise BackendError(f'Transformers could not load this model: {exc}') from exc

    def stream_chat(self, messages, params):
        if not self.loaded:
            raise BackendError('Load a local model before chatting.')
        from threading import Thread
        from transformers import TextIteratorStreamer
        prompt = self.tokenizer.apply_chat_template(
            messages, tokenize=False, add_generation_prompt=True)
        inputs = self.tokenizer(prompt, return_tensors='pt').to(self.model.device)
        streamer = TextIteratorStreamer(self.tokenizer, skip_prompt=True, skip_special_tokens=True)
        options = dict(inputs, streamer=streamer, max_new_tokens=int(params.get('max_tokens', 120)),
                       do_sample=float(params.get('temperature', 0.7)) > 0,
                       temperature=max(float(params.get('temperature', 0.7)), 1e-5),
                       top_p=float(params.get('top_p', 0.9)),
                       repetition_penalty=float(params.get('repetition_penalty', 1.08)))
        thread = Thread(target=self.model.generate, kwargs=options, daemon=True)
        thread.start()
        for text in streamer:
            if text:
                yield text
        thread.join()

    def unload(self):
        self.model = self.tokenizer = None
        self.loaded = False

