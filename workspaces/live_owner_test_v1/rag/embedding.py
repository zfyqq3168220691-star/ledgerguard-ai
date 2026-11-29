import json,hashlib,threading
from functools import lru_cache
from . import OUTPUT

class Embedding:
    def __init__(self):
        import onnxruntime as ort
        ort.disable_telemetry_events()
        from tokenizers import Tokenizer
        self.root=OUTPUT/'models/bge-small-zh-v1.5'
        self.manifest=json.loads((self.root/'manifest.json').read_bytes())
        for name,entry in self.manifest['files'].items():
            if hashlib.sha256((self.root/name).read_bytes()).hexdigest()!=entry['sha256']:raise ValueError('MODEL_HASH_MISMATCH')
        self.tokenizer=Tokenizer.from_file(str(self.root/'tokenizer.json'))
        self.tokenizer.enable_truncation(max_length=512);self.tokenizer.enable_padding()
        options=ort.SessionOptions();options.intra_op_num_threads=2;options.inter_op_num_threads=1
        self.session=ort.InferenceSession(str(self.root/'onnx/model_quantized.onnx'),sess_options=options,providers=['CPUExecutionProvider'])
        self.lock=threading.Lock()

    def encode(self,texts,query=False):
        import numpy as np
        if not texts:return np.zeros((0,512),dtype=np.float32)
        if query:texts=['为这个句子生成表示以用于检索相关文章：'+x for x in texts]
        with self.lock:
            rows=self.tokenizer.encode_batch(texts)
            inputs={'input_ids':np.array([r.ids for r in rows],dtype=np.int64),
                    'attention_mask':np.array([r.attention_mask for r in rows],dtype=np.int64),
                    'token_type_ids':np.array([r.type_ids for r in rows],dtype=np.int64)}
            values=self.session.run(None,{x.name:inputs[x.name] for x in self.session.get_inputs()})[0]
        vectors=values[:,0,:] if len(values.shape)==3 else values
        return (vectors/np.maximum(np.linalg.norm(vectors,axis=1,keepdims=True),1e-12)).astype(np.float32)

@lru_cache(maxsize=1)
def model():return Embedding()
