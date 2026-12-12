import FacultiesStatistics from '@/components/statistics/FacultiesStatistics';

export default function HodStatisticsPage() {
  return (
    <FacultiesStatistics
      title="Статистика кафедры"
      summaryLabel="Сводка по кафедре:"
      level="department"
    />
  );
}
