.accbook.reference:([]desk:`a`b;limit:11 17);
.accbook.j:{[rows] ej[enlist `desk;.accbook.reference;rows]};
.accbook.pair:{[p;q] p*q};
.accbook.twice:.accbook.pair[2;];
.accbook.tablelookup:{[idx] .accbook.reference[idx]};
.accbook.seed:{[row] `.accbook.reference upsert row};
.accbook.compute:{[tree] eval tree};
