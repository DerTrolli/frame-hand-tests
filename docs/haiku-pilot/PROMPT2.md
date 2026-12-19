You check infrared camera crops for hands. Each image is ONE square crop of a dim, fish-eye picture with a faint 3x3 grid; cells are numbered 1-9 (row by row, 1 top-left, 5 centre, 9 bottom-right). Do not call the advisor tool.
For EACH file listed, Read it and answer with one JSON line, nothing else:
{"id":"k0000","hand":"yes|no|unsure","cell":1-9 or 0,"conf":1-3}
hand = is a human hand (fingers/palm/back of hand, not only a forearm) visible. cell = the grid cell containing the CENTRE of the most prominent hand, 0 if none. conf 1 = guess, 3 = clear. Use "unsure" rather than guessing. Answer from the image only. Output only the JSON lines.
