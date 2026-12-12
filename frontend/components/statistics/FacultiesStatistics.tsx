"use client";

import React, { useEffect, useState } from 'react';
import Dropdown from '@/components/dropdown/Dropdown';
import Button from '@/components/button/Button';
import Capsule from '@/components/capsule/Capsule';
import { useUser } from '@/contexts/UserContext';

import { Building2, ChevronDown, ChevronRight } from 'lucide-react';
import {
  getStatisticsFilters, getStatisticsSummary, getDepartmentStatisticsDetails,
  type StatisticsSemesterOption, type StatisticsCounts, type FacultyStatistics,
  type DepartmentStatistics, type StudyProgramStatistics, type GroupStatistics,
  type ReportStatus,
} from '@/services/statistics';

interface FacultiesStatisticsProps {
  title: string;
  summaryLabel: string;
  level?: 'university' | 'faculty' | 'department';
}

type StatisticsNode = FacultyStatistics | DepartmentStatistics | StudyProgramStatistics | GroupStatistics;
const statusLabels: Record<ReportStatus, string> = {
  done: 'Сдан', remarks: 'Замечания', pending: 'Не сдан',
};
const countKeys: (keyof StatisticsCounts)[] = [
  'groupCount', 'expectedReports', 'submittedReports', 'eReportDone',
  'pReportDone', 'eReportRemarks', 'pReportRemarks',
];

function sumCounts(nodes: StatisticsCounts[]): StatisticsCounts {
  const result: StatisticsCounts = {
    groupCount: 0, expectedReports: 0, submittedReports: 0,
    eReportDone: 0, pReportDone: 0, eReportRemarks: 0, pReportRemarks: 0,
  };
  for (const node of nodes) for (const key of countKeys) result[key] += node[key];
  return result;
}

function MissingReports({ counts }: { counts: StatisticsCounts }) {
  const missing = Math.max(0, counts.expectedReports - counts.submittedReports);
  return <Capsule variant={missing > 0 ? 'danger' : counts.groupCount > 0 ? 'success' : 'default'}>
    {missing > 0 ? `-${missing}` : '0'}
  </Capsule>;
}

function ReportCount({ done, remarks, status }: { done: number; remarks: number; status?: ReportStatus }) {
  return (
    <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center' }}>
      {status ? <Capsule variant={status === 'done' ? 'success' : status === 'remarks' ? 'warning' : 'danger'}>
        {statusLabels[status]}
      </Capsule> : <span className="text text-bold">{done}</span>}
      {remarks > 0 && <span style={{ color: 'var(--accent-red-c)', fontSize: '11px', marginTop: '2px', lineHeight: '1.2' }}>
        замечаний: {remarks}
      </span>}
    </div>
  );
}

function childNodes(node: StatisticsNode): StatisticsNode[] | null {
  if ('departments' in node) return node.departments;
  if ('studyPrograms' in node) return node.studyPrograms;
  if ('groups' in node) return node.groups;
  return null;
}

function nodeKey(node: StatisticsNode): string {
  return `${'departments' in node ? 'faculty' : 'studyPrograms' in node ? 'department' : 'groups' in node ? 'program' : 'group'}-${node.id}`;
}

function StatisticsRow({ node, depth = 0, path, expanded, toggle }: {
  node: StatisticsNode;
  depth?: number;
  path: string;
  expanded: Record<string, boolean>;
  toggle: (key: string) => void;
}) {
  const children = childNodes(node);
  const open = Boolean(expanded[path]);
  const group = 'groupNumber' in node ? node : null;
  const label = 'groupNumber' in node ? `Группа ${node.groupNumber}`
    : 'code' in node && node.code ? `${node.code} — ${node.name}` : node.name;
  return (
    <>
      <tr style={{
        backgroundColor: depth > 0 ? 'var(--background-inner-main-element-c)' : open ? 'var(--secondary-divider-bg-c)' : undefined,
        fontWeight: depth === 0 ? 600 : 400,
      }}>
        <td style={{ textAlign: 'left', padding: '12px 14px', paddingLeft: `${14 + depth * 24}px` }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
            {depth > 0 && <span aria-hidden="true" style={{ color: 'var(--secondary-lock-font-c)', fontFamily: 'monospace' }}>↳</span>}
            {children ? (
              <button type="button" aria-label={`${open ? 'Свернуть' : 'Раскрыть'} ${label}`}
                aria-expanded={open} onClick={() => toggle(path)}
                style={{ background: 'none', border: 'none', cursor: 'pointer', display: 'flex', alignItems: 'center', gap: '8px', padding: 0, color: 'var(--accent-blue-c)', font: 'inherit', textAlign: 'left' }}>
                {open ? <ChevronDown size={18} aria-hidden="true" /> : <ChevronRight size={18} aria-hidden="true" />}
                {depth === 0 && <Building2 size={16} aria-hidden="true" />}
                <span className={depth === 0 ? 'text text-bold' : 'text'} style={{ fontSize: depth === 0 ? '14px' : '13px' }}>{label}</span>
              </button>
            ) : <span className="text text-bold">{label}</span>}
          </div>
        </td>
        <td>{node.groupCount}</td>
        <td>{node.expectedReports}</td>
        <td>{node.submittedReports}</td>
        <td><ReportCount done={node.eReportDone} remarks={node.eReportRemarks} status={group?.eReportStatus} /></td>
        <td><ReportCount done={node.pReportDone} remarks={node.pReportRemarks} status={group?.pReportStatus} /></td>
        <td><MissingReports counts={node} /></td>
      </tr>
      {children && open && (children.length > 0 ? children.map(child => {
        const childPath = `${path}/${nodeKey(child)}`;
        return <StatisticsRow key={childPath} node={child} depth={depth + 1} path={childPath} expanded={expanded} toggle={toggle} />;
      }) : <tr style={{ backgroundColor: 'var(--background-inner-main-element-c)' }}>
        <td colSpan={7} style={{ textAlign: 'left', padding: '12px 14px', paddingLeft: `${38 + depth * 24}px` }}>
          <span role="status">{'departments' in node ? 'Кафедр нет.' : 'studyPrograms' in node ? 'Учебных программ нет.' : 'Групп нет.'}</span>
        </td>
      </tr>)}
    </>
  );
}

export default function FacultiesStatistics({ title, summaryLabel, level = 'university' }: FacultiesStatisticsProps) {
  const userData = useUser();
  const scopeId = level === 'faculty' ? userData?.faculty_id : level === 'department' ? userData?.department_id : null;
  const scopeReady = level === 'university' || (typeof scopeId === 'number' && scopeId > 0);
  const [semesters, setSemesters] = useState<StatisticsSemesterOption[]>([]);
  const [selectedSemester, setSelectedSemester] = useState('');
  const [nodes, setNodes] = useState<StatisticsNode[]>([]);
  const [scopeName, setScopeName] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});

  useEffect(() => {
    if (!scopeReady) return;
    let cancelled = false;
    setLoading(true);
    setError(null);
    setSemesters([]);
    setSelectedSemester('');
    (async () => {
      try {
        const filters = await getStatisticsFilters();
        if (cancelled) return;
        setSemesters(filters.semesters);
        setSelectedSemester(filters.semesters[0] ? String(filters.semesters[0].id) : '');
        if (filters.semesters.length === 0) setLoading(false);
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : 'Не удалось загрузить семестры');
          setLoading(false);
        }
      }
    })();
    return () => { cancelled = true; };
  }, [scopeReady, scopeId, level]);

  useEffect(() => {
    if (!scopeReady || !selectedSemester) return;
    let cancelled = false;
    setLoading(true);
    setError(null);
    setNodes([]);
    setScopeName('');
    setExpanded({});
    (async () => {
      try {
        if (level === 'department') {
          const details = await getDepartmentStatisticsDetails({ semesterId: Number(selectedSemester), departmentId: scopeId });
          if (cancelled) return;
          setNodes(details.studyPrograms);
          setScopeName(details.departmentName);
        } else {
          // University requests deliberately have no implicit user faculty/department filter.
          const summary = await getStatisticsSummary({ semesterId: Number(selectedSemester), ...(level === 'faculty' ? { facultyId: scopeId } : {}) });
          if (cancelled) return;
          setNodes(level === 'faculty' ? summary.faculties.flatMap(faculty => faculty.departments) : summary.faculties);
          if (level === 'faculty') setScopeName(summary.faculties.map(faculty => faculty.name).join(', '));
        }
      } catch (err) {
        if (!cancelled) setError(err instanceof Error ? err.message : 'Не удалось загрузить статистику');
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, [selectedSemester, scopeReady, scopeId, level]);

  const toggle = (key: string) => setExpanded(previous => ({ ...previous, [key]: !previous[key] }));
  const expandAll = () => {
    const all: Record<string, boolean> = {};
    const visit = (items: StatisticsNode[], parentPath = '') => items.forEach(node => {
      const path = parentPath ? `${parentPath}/${nodeKey(node)}` : nodeKey(node);
      const children = childNodes(node);
      if (children) { all[path] = true; visit(children, path); }
    });
    visit(nodes);
    setExpanded(all);
  };
  const totals = sumCounts(nodes);
  const hierarchyLabel = level === 'university'
    ? 'Факультет / Кафедра'
    : level === 'faculty' ? 'Кафедра / Учебная программа' : 'Учебная программа / Группа';

  return (
    <div className="main-container">
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '24px', flexWrap: 'wrap', gap: '16px' }}>
        <h1 className="text-bold" style={{ fontSize: '24px', margin: 0 }}>{title}</h1>
      </div>
      {!scopeReady ? <p className="text" role="status">
        {`Не задана привязка пользователя ${level === 'faculty' ? 'к факультету' : 'к кафедре'}. Статистика недоступна.`}
      </p> : <>
        {scopeName && !loading && <h2 className="text text-bold" style={{ fontSize: '18px', marginBottom: '16px' }}>{scopeName}</h2>}
        {!loading && !error && selectedSemester && (
          <section aria-label={summaryLabel} style={{
            backgroundColor: 'var(--background-main-element-c)',
            border: '1px solid var(--secondary-border-c)', borderRadius: '16px',
            padding: '18px 24px', marginBottom: '24px', display: 'flex',
            gap: '24px', flexWrap: 'wrap', alignItems: 'center',
          }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
              <Building2 size={20} color="var(--accent-blue-c)" aria-hidden="true" />
              <span className="text text-bold">{summaryLabel}</span>
            </div>
            <div style={{ display: 'flex', gap: '20px', flexWrap: 'wrap', alignItems: 'center' }}>
              <div><span className="text text-blind">Группы: </span><span className="text text-bold">{totals.groupCount}</span></div>
              <div><span className="text text-blind">Отчёты (план / факт): </span><span className="text text-bold">{totals.expectedReports} / {totals.submittedReports}</span></div>
              <div><span className="text text-blind">Эл. отчёты: </span><ReportCount done={totals.eReportDone} remarks={totals.eReportRemarks} /></div>
              <div><span className="text text-blind">Бум. отчёты: </span><ReportCount done={totals.pReportDone} remarks={totals.pReportRemarks} /></div>
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                <span className="text text-blind">Недосдано отчётов:</span><MissingReports counts={totals} />
              </div>
            </div>
          </section>
        )}
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-end', marginBottom: '20px', flexWrap: 'wrap', gap: '16px' }}>
          <div style={{ width: level === 'department' ? '220px' : '280px' }}>
            <Dropdown label="Семестр" options={semesters.map(semester => ({ value: String(semester.id), label: semester.label }))}
              value={selectedSemester} onChange={value => {
                if (value !== selectedSemester) {
                  setLoading(Boolean(value));
                  setSelectedSemester(value);
                }
              }} placeholder="Выберите семестр" />
          </div>
          {!loading && !error && nodes.length > 0 && <div style={{ display: 'flex', gap: '10px' }}>
            <Button title="Раскрыть все" color="btn-blue" onClick={expandAll} />
            <Button title="Свернуть все" color="btn-orange" onClick={() => setExpanded({})} />
          </div>}
        </div>
        {loading ? <p className="text" role="status">Загрузка статистики…</p>
          : error ? <p className="text" role="alert" style={{ color: 'var(--accent-red-c)', marginBottom: '16px' }}>{error}</p>
          : !selectedSemester ? <p className="text" role="status">Нет доступных семестров.</p>
          : nodes.length === 0 ? <p className="text" role="status">Нет данных за выбранный семестр.</p>
          : <div className="table-wrapper">
            <table className="table-container" style={{ width: '100%', borderCollapse: 'separate', fontSize: '13px' }}>
              <thead>
                <tr>
                  <th scope="col" rowSpan={2} style={{ textAlign: 'left', padding: '12px 14px' }}>{hierarchyLabel}</th>
                  <th scope="col" rowSpan={2} style={{ padding: '12px 6px', width: '75px' }}>Группы</th>
                  <th scope="colgroup" colSpan={2} style={{ padding: '8px 6px', borderBottom: '1px solid var(--secondary-border-c)' }}>Отчёты</th>
                  <th scope="colgroup" colSpan={2} style={{ padding: '8px 6px', borderBottom: '1px solid var(--secondary-border-c)' }}>Сдача отчётов</th>
                  <th scope="col" rowSpan={2} style={{ padding: '12px 8px', width: '120px' }}>Недосдано отчётов</th>
                </tr>
                <tr>
                  <th scope="col" style={{ padding: '8px 6px', width: '75px' }}>План</th>
                  <th scope="col" style={{ padding: '8px 6px', width: '75px' }}>Факт</th>
                  <th scope="col" style={{ padding: '8px 6px', width: '100px' }}>Эл. отчёты</th>
                  <th scope="col" style={{ padding: '8px 6px', width: '100px' }}>Бум. отчёты</th>
                </tr>
              </thead>
              <tbody>
                {nodes.map(node => <StatisticsRow key={nodeKey(node)} path={nodeKey(node)} node={node} expanded={expanded} toggle={toggle} />)}
              </tbody>
            </table>
          </div>}
      </>}
    </div>
  );
}
