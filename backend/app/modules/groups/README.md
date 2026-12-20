# Курс группы в семестре

Для выбранного семестра запросите `GET /groups/testing-overview?period_id=10`.
Пути приведены относительно префикса API. Идентификатор семестра берите из
`GET /periods`. Параметр `period_id` задаёт семестр для курса и сохраняет
историю проверок. Фильтры `academic_year` и `semester` также определяют
семестр для курса, если вместе выбирают ровно один период.

Пример полей одной группы из `items`

```json
{
  "id": 1,
  "name": "251-101",
  "admission_year": 2025,
  "education_level": "bachelor",
  "study_form": "full_time",
  "course_period_id": 10,
  "course": 2,
  "course_overridden": false
}
```

Для бакалавриата, специалитета и магистратуры используются значения
`bachelor`, `specialist`, `master`. Формы обучения — `full_time` (очная),
`part_time` (очно-заочная), `extramural` (заочная). Неизвестные значения
возвращаются как `null`.

ЛПР и администратор могут уточнить курс через `PUT /groups/1/course`.

```json
{"period_id": 10, "course": 1}
```

При повторном запросе группа получит `course: 1` и `course_overridden: true`
только для периода 10. Для возврата к расчёту передайте `"course": null`.
Закрытый или завершившийся семестр доступен только для чтения (HTTP 409
при попытке изменения). Без уточнения курс равен начальному году учебного
года минус год поступления плюс один. Если год поступления отсутствует
или группа ещё не поступила, курс пустой.

## Подготовка базы

В автономном стенде `python -m app.db.bootstrap` создаёт недостающую
таблицу при запуске сервиса `migrate`. Уровень хранится в существующем
`study_groups.education_level`, форма обучения — в свойствах `py.group`
вместе с годом поступления.

Для общей MySQL перед развёртыванием API администратору базы нужно применить
следующую миграцию. Сам API при запуске только проверяет схему.

```sql
CREATE TABLE IF NOT EXISTS group_course_overrides (
    group_id INT NOT NULL,
    semester_id INT NOT NULL,
    course INT NOT NULL,
    PRIMARY KEY (group_id, semester_id),
    FOREIGN KEY (group_id) REFERENCES study_groups(id),
    FOREIGN KEY (semester_id) REFERENCES semesters(id),
    CONSTRAINT CK_group_course_positive CHECK (course > 0)
) DEFAULT CHARSET=utf8mb4;
```
