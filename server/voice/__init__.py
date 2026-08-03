"""Voice agent: text-to-speech synthesis (and, later, phone + realtime).

The RAG "brain" (server.channels.pipeline.process_query) is shared with every
other channel; this package only adds the audio layer on top.
"""
