\l src/pricing.q
.cs.check:{[x].tst.musteq[x;2]}
.cs.dynamic:"generated name";
.tst.desc["Desk pricing"]{
  before{.cs.ready::1b};
  should["keeps the row count"]{
    vals:.desk.net[2 4];
    (count vals) musteq 2;
  };
  alt{
    alt{
      it["checks price and a conditional floor"]{
        n:.desk.net[2];
        .tst.musteq[n;2];
        if[0b;.tst.mustgt[n;200]];
      };
    };
  };
  shouldEach["checks a tier";([]qty:2 4;expected:2 4)]{[qty;expected]
    (.desk.net qty) musteq expected;
  };
  should["repeated"]{
    (.desk.net 2) musteq 2;
  };
  should["repeated"]{
    (.desk.net 4) mustgt 3;
  };
  should["a helper owns the assertion"]{
    .cs.check .desk.net 2;
  };
  should["a local word and quoted decoys"]{
    musteq:{[a;b]a+b};
    n:.desk.net 2;
    s:"n mustgt 99";
    / n mustne 0
    musteq[n;0];
  };
  should[.cs.dynamic]{
    (.desk.net 2) musteq 2;
  };
  should["runtime rows"]{
    .tst.forall[([]qty:2 4;expected:2 4);{[qty;expected]
      .tst.musteq[.desk.net qty;expected]
    }];
  };
}
.tst.desc["Risk pricing"]{
  should["repeated"]{
    (.desk.net 10) musteq 10;
  };
}
