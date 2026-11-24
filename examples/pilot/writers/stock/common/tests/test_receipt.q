\l src/receipt.q
.stock.moves:([]qty:3 8);
.tst.desc["Receipt quantities"]{
  should["append one receipt"]{
    n:.stock.receive[12;5];
    `:state.json 0:enlist .j.j `returnedRows`storedQuantities!(n;.stock.moves`qty);
    n musteq 3;
  };
}
