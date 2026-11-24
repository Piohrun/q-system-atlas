/ Typed argument, return and stored values are synthetic. Reset the state for each scenario.
.fixture.price:{[label;px]
 .desk.last:0Nj;
 result:.desk.mark px;
 values:`returned`returnType`stored`storedType!(result;type result;.desk.last;type .desk.last);
 -1 .j.j `function`scenario`input`values!(`.desk.mark;label;.Q.s1 -8!px;values);
 };
.fixture.price["Positive price";10j];
.fixture.price["Negative price";-10j];
.fixture.input:42j;
.fixture.result:.desk.size .fixture.input;
.fixture.values:`returned`returnType!(.fixture.result;type .fixture.result);
-1 .j.j `function`scenario`input`values!(`.desk.size;"Size type";.Q.s1 -8!.fixture.input;.fixture.values);
exit 0
