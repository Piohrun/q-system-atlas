/ Application timing has ended. The second clock covers q's JSONL file write.
.ipcrate.export:{[destination]
 t:.z.p;
 lines:.atlasbuf.finish[];
 encode:"j"$.z.p-t;
 t:.z.p;
 destination 0:lines;
 write:"j"$.z.p-t;
 `encode_ns`write_ns!(encode;write)};
