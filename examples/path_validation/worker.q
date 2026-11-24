\d .pathcheck
hits:0;
combine:{[left;right].pathcheck.hits+:1;left+right};
brackets:{[left;right]combine[left;right]};
curried:{[left;right]combine[left] right};
bare:{[left;right]left combine right};
eachBoth:{[left;right]left combine' right};
eachBrackets:{[left;right]combine'[left;right]};
shadowEach:{[left;right;combine]left combine' right};
constructed:{[left]combine[left;]};
\d .
