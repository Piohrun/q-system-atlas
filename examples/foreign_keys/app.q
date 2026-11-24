/ Synthetic, two event rows with identical input names across foreign-key rebindings.
fkAreaEast:([id:1 2]region:`NE`SE)
fkAreaWest:([id:1 2]region:`NW`SW)
fkPeopleA:([id:7 9]desk:`credit`fx;area:`fkAreaEast$1 2)
fkPeopleB:([id:7 9]desk:`equity`rates;area:`fkAreaWest$2 1)
.fk.rows:([]trader:`fkPeopleA$9 7;ts:2024.05.01D10:15:00.000000000 2024.05.02D18:30:00.000000000;qty:5 8)
.fk.desk:{[]select v:trader.desk from .fk.rows}
.fk.region:{[]select v:trader.area.region from .fk.rows}
.fk.minute:{[]select v:ts.minute from .fk.rows}
.fk.plain:{[]select v:qty from .fk.rows}
.fk.missing:{[]select v:trader.missing from .fk.rows}
