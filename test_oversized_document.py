import unittest

from opencontext.context_processing.chunker.chunkers import ChunkingConfig
from opencontext.context_processing.chunker.document_text_chunker import DocumentTextChunker


class OversizedDocumentTest(unittest.TestCase):
    def test_preserve_long_paragraphs_in_fallback_buffers(self):
        chunker = DocumentTextChunker(ChunkingConfig(max_chunk_size=1000, min_chunk_size=100))
        for text in ("a" * 10001, "b" * 10000 + "."):
            with self.subTest(ending=text[-1]):
                buffers, _, _ = chunker._collect_buffers([text])
                self.assertEqual("".join(value for value, _ in buffers), text)
                self.assertTrue(all(len(value) <= 1000 for value, _ in buffers))
