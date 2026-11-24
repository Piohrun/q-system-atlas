/ The synthetic synchronous callback increments its own rejection counter in .epoch.reject.
.epoch.withWriteMarkers:.epoch.handle;
.epoch.handle:{[m]
 priorCount:.epoch.errors;
 result:.epoch.withWriteMarkers m;
 if[priorCount<.epoch.errors;.atrace.emit[`reject;m 1;"tp";m 2;`rejected;0Nj]];
 result};
