\l src/pricing.q
trade:([]px:10 20);
.tst.desc["Repricing"]{
  should["preserve the row count"]{
    n:.desk.reprice[];
    `:state.json 0:enlist .j.j `returnedRows`storedPrices!(n;trade`px);
    n musteq 2;
  };
}
