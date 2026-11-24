\l flows.q
tablesForControl:`.feed.trade`.risk.exposures;
fieldsFor:{[tableName] select field:c,qtype:t from 0!meta value tableName};
-1 .j.j tablesForControl!fieldsFor each tablesForControl;
exit 0
