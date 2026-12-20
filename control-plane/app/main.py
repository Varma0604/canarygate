"""PostgreSQL-backed release policy and run-report control plane."""
import os
from datetime import datetime, timezone
from typing import Any
from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field
from prometheus_client import Counter, Histogram, make_asgi_app
from sqlalchemy import DateTime, Float, ForeignKey, Integer, JSON, String, create_engine, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, sessionmaker
from .queue import enqueue

URL=os.getenv("DATABASE_URL","sqlite:///./canarygate.db")
engine=create_engine(URL,connect_args={"check_same_thread":False} if URL.startswith("sqlite") else {})
Sessions=sessionmaker(engine,expire_on_commit=False)
class Base(DeclarativeBase): pass
class Service(Base):
    __tablename__="services";id:Mapped[int]=mapped_column(primary_key=True);name:Mapped[str]=mapped_column(String(120),unique=True);runs:Mapped[list["Run"]]=relationship(back_populates="service")
class Policy(Base):
    __tablename__="slo_policies";id:Mapped[int]=mapped_column(primary_key=True);service_id:Mapped[int]=mapped_column(ForeignKey("services.id"),unique=True);max_p95_regression_pct:Mapped[float]=mapped_column(Float,default=15)
class Run(Base):
    __tablename__="runs";id:Mapped[int]=mapped_column(primary_key=True);service_id:Mapped[int]=mapped_column(ForeignKey("services.id"));created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True));baseline_p50_ms:Mapped[float]=mapped_column(Float);baseline_p95_ms:Mapped[float]=mapped_column(Float);canary_p50_ms:Mapped[float]=mapped_column(Float);canary_p95_ms:Mapped[float]=mapped_column(Float);total:Mapped[int]=mapped_column(Integer);status_mismatches:Mapped[int]=mapped_column(Integer);diffs:Mapped[list]=mapped_column(JSON);decision:Mapped[str]=mapped_column(String(12));explanation:Mapped[str]=mapped_column(String(1000));p95_regression_pct:Mapped[float]=mapped_column(Float);service:Mapped[Service]=relationship(back_populates="runs")
Base.metadata.create_all(engine)
app=FastAPI(title="CanaryGate Control Plane",version="0.2.0")
created=Counter("canarygate_runs_created_total","Release reports received");decisions=Counter("canarygate_gate_decisions_total","Gate decisions",["decision"]);latency=Histogram("canarygate_report_latency_ms","Replay latency",["target"])
class Diff(BaseModel): path:str;kind:str;baseline:Any|None=None;canary:Any|None=None
class Report(BaseModel): service:str="unknown";baseline_p50_ms:float=Field(ge=0);baseline_p95_ms:float=Field(ge=0);canary_p50_ms:float=Field(ge=0);canary_p95_ms:float=Field(ge=0);total:int=Field(ge=0);status_mismatches:int=Field(ge=0);diffs:list[Diff]=Field(default_factory=list);max_p95_regression_pct:float=Field(default=15,ge=0)
class PolicyInput(BaseModel): max_p95_regression_pct:float=Field(ge=0)
def session():
    db=Sessions()
    try:yield db
    finally:db.close()
def summary(r:Report,decision:str,regression:float)->str:
    breaking=[d for d in r.diffs if d.kind in {"removed_field","type_changed","status_changed"}]
    if breaking:return "Observed breaking differences: "+", ".join(f"{d.path} ({d.kind})" for d in breaking[:3])+"."
    if decision=="BLOCK":return f"Observed P95 regression of {regression:.1f}% exceeds {r.max_p95_regression_pct:.1f}% policy."
    return f"No breaking response differences; P95 regression is {regression:.1f}%."
def grounded(text:str,r:Report)->bool:
    valid={d.path for d in r.diffs}
    return all(not token.startswith("$") or token.rstrip(".,)") in valid for token in text.split())
def evaluate(r:Report)->tuple[str,str,float]:
    regression=0 if r.baseline_p95_ms==0 else 100*(r.canary_p95_ms-r.baseline_p95_ms)/r.baseline_p95_ms;breaking=any(d.kind in {"removed_field","type_changed","status_changed"} for d in r.diffs);decision="BLOCK" if breaking or regression>r.max_p95_regression_pct else "APPROVE";text=summary(r,decision,regression)
    if not grounded(text,r):raise ValueError("summary contains unobserved evidence")
    return decision,text,regression
def present(run:Run):return {"id":f"run_{run.id:05d}","service":run.service.name,"created_at":run.created_at.isoformat(),"baseline_p50_ms":run.baseline_p50_ms,"baseline_p95_ms":run.baseline_p95_ms,"canary_p50_ms":run.canary_p50_ms,"canary_p95_ms":run.canary_p95_ms,"total":run.total,"status_mismatches":run.status_mismatches,"diffs":run.diffs,"decision":run.decision,"explanation":run.explanation,"p95_regression_pct":run.p95_regression_pct}
@app.get("/health")
def health():return {"status":"ok","time":datetime.now(timezone.utc).isoformat()}
@app.put("/services/{name}/policy")
def set_policy(name:str,data:PolicyInput,db:Session=Depends(session)):
    service=db.scalar(select(Service).where(Service.name==name)) or Service(name=name);db.add(service);db.flush();policy=db.scalar(select(Policy).where(Policy.service_id==service.id)) or Policy(service_id=service.id);policy.max_p95_regression_pct=data.max_p95_regression_pct;db.add(policy);db.commit();return {"service":name,**data.model_dump()}
@app.post("/runs",status_code=201)
def create_run(report:Report,db:Session=Depends(session)):
    service=db.scalar(select(Service).where(Service.name==report.service)) or Service(name=report.service);db.add(service);db.flush();policy=db.scalar(select(Policy).where(Policy.service_id==service.id));report.max_p95_regression_pct=policy.max_p95_regression_pct if policy else report.max_p95_regression_pct;decision,text,regression=evaluate(report);run=Run(service_id=service.id,created_at=datetime.now(timezone.utc),baseline_p50_ms=report.baseline_p50_ms,baseline_p95_ms=report.baseline_p95_ms,canary_p50_ms=report.canary_p50_ms,canary_p95_ms=report.canary_p95_ms,total=report.total,status_mismatches=report.status_mismatches,diffs=[x.model_dump() for x in report.diffs],decision=decision,explanation=text,p95_regression_pct=round(regression,2));db.add(run);db.commit();db.refresh(run);created.inc();decisions.labels(decision).inc();latency.labels("baseline").observe(report.baseline_p95_ms);latency.labels("canary").observe(report.canary_p95_ms);return present(run)
@app.post("/runs/queue",status_code=202)
def queue_run(report:Report):
    enqueue(report.model_dump(mode="json"));return {"queued":True,"queue":"canarygate:reports"}
@app.get("/runs")
def list_runs(db:Session=Depends(session)):return [present(x) for x in db.scalars(select(Run).order_by(Run.id.desc())).all()]
@app.get("/runs/{run_id}")
def get_run(run_id:int,db:Session=Depends(session)):
    run=db.get(Run,run_id)
    if not run:raise HTTPException(404,"run not found")
    return present(run)
app.mount("/metrics",make_asgi_app())
